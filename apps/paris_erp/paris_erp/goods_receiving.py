"""D-145 item 3 (owner, 26 Dec 2026): GOODS RECEIVING AT THE BRANCH, QUANTITIES ONLY. Desk page /desk/paris-goods-receiving («استلام بضاعة»).

pending(): the submitted Purchase Orders coming to the caller's branch (an order line's warehouse is his branch) and not fully received: for
the branch's stock keeper (his one PARIS Stock Keeper warehouse) or a branch manager (his branches); the owner sees every branch. Each line
carries its code, name, unit and quantities only (SAFE_LINE): no rate, amount, price or total is read into the answer.
count(purchase_order, lines, note): what he counted, per order line. The server makes a DRAFT Purchase Receipt from the order, line by line
(ERPNext's own order-to-receipt mapping, run on the server without asking him for rights on buying documents: the prices never reach
him), with the counted
quantities in his branch, and never submits it: the owner or the accountant checks and submits it on the desk. Every difference from what was
still due is in the answer and in the audit log (goods_counted). One draft per order at a time (BUSY until it is submitted or deleted).
Refusals: NOT_A_RECEIVER (not a keeper, manager or the owner), NOT_YOUR_BRANCH, BAD_PAYLOAD, BUSY."""
import json

import frappe
from frappe import _
from frappe.utils import cstr, flt

from paris_erp import branch as B

PO, POI, PR, PRI = "Purchase Order", "Purchase Order Item", "Purchase Receipt", "Purchase Receipt Item"
SAFE_LINE = ("row", "item_code", "item_name", "uom", "ordered", "received", "due")
LIMIT = 100
_SANCTIONED = set()       # id() of the Purchase Receipt objects count() is inserting right now (server code only; nothing in a request can name one)


def sanctioned(doc, method=None):
    """branch.guard_stock_document asks this first: True only for the very DRAFT Purchase Receipt count() is inserting, in its validate."""
    return id(doc) in _SANCTIONED and doc.doctype == PR and method == "validate" and doc.is_new() and not doc.docstatus


def _refuse(code, msg, exc=frappe.PermissionError):
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_("PARIS"))


def _branches(user):
    """None = every branch (the owner); else the branches he receives for."""
    from paris_erp.owner import is_owner
    from paris_erp.stock_keeper_logic import KEEPER_ROLE

    if is_owner(user):
        return None
    roles = set(frappe.get_roles(user))
    out = set()
    if KEEPER_ROLE in roles and B.keeper_branch(user):
        out.add(B.keeper_branch(user))
    if B.MANAGER_ROLE in roles:
        out |= {b for b in B.user_branches(user) if B.manages_branch(b, user)}
    if not out:
        _refuse("NOT_A_RECEIVER", _("Receiving goods is for the branch's stock keeper or manager."))
    return sorted(out)


def _lines(po, br):
    rows = frappe.get_all(POI, filters={"parent": po, "parenttype": PO, "delivered_by_supplier": ["!=", 1]},
                          fields=["name", "item_code", "item_name", "uom", "qty", "received_qty", "warehouse"], order_by="idx asc")
    return [{"row": r.name, "item_code": r.item_code, "item_name": r.item_name, "uom": r.uom, "ordered": flt(r.qty), "received": flt(r.received_qty),
             "due": max(0.0, flt(r.qty) - flt(r.received_qty)), "warehouse": r.warehouse} for r in rows if br is None or r.warehouse in br]


def _busy(po, lock=False):
    # lock=True inside count(): a locking read sees the latest committed drafts (a plain read keeps the request's old snapshot under
    # REPEATABLE READ, so a second count that waited on the order's lock would not see the first one's draft)
    return frappe.db.sql(f"""select distinct pr.name from `tab{PR}` pr join `tab{PRI}` i on i.parent = pr.name
                             where pr.docstatus = 0 and i.purchase_order = %s{" for update" if lock else ""}""", (po,), pluck=True)


def _open_order(po):
    h = frappe.db.get_value(PO, po, ["docstatus", "status", "per_received"], as_dict=True)
    return bool(h) and h.docstatus == 1 and h.status not in ("Closed", "Completed", "On Hold") and flt(h.per_received) < 100


@frappe.whitelist(methods=["GET"])
def pending():
    user = frappe.session.user
    br = _branches(user)
    cond, args = "", {}
    if br is not None:
        cond = "and i.warehouse in %(br)s"
        args["br"] = tuple(br or ["-"])
    names = frappe.db.sql(f"""select distinct po.name from `tab{PO}` po join `tab{POI}` i on i.parent = po.name and i.parenttype = '{PO}'
                              where po.docstatus = 1 and po.status not in ('Closed', 'Completed', 'On Hold') and ifnull(po.per_received, 0) < 100
                                and i.qty > ifnull(i.received_qty, 0) {cond}
                              order by po.schedule_date asc limit {LIMIT}""", args, pluck=True)
    out = []
    for n in names:
        h = frappe.db.get_value(PO, n, ["supplier_name", "schedule_date"], as_dict=True) or {}
        lines = [{k: x[k] for k in SAFE_LINE} for x in _lines(n, br) if x["due"] > 0]
        if lines:
            out.append({"purchase_order": n, "supplier": h.get("supplier_name"), "expected": cstr(h.get("schedule_date")), "lines": lines,
                        "waiting_draft": bool(_busy(n))})
    return {"branches": br, "orders": out}


def _draft(purchase_order, counted, mine):
    """ERPNext's own Purchase Order -> Purchase Receipt mapping (the same table map as its make_purchase_receipt, and its set_missing_values:
    rates, taxes, discounts, address, linked request and sales order carried from the order on the server), mapped without asking the
    caller for read / create rights on buying documents (branch staff never get them), keeping only the counted lines at the counted
    pieces."""
    from frappe.model.mapper import get_mapped_doc

    def update_item(obj, target, source_parent):
        q = counted[obj.name]
        target.qty = q
        target.received_qty = q
        target.stock_qty = q * flt(obj.conversion_factor)
        target.amount = q * flt(obj.rate)
        target.base_amount = q * flt(obj.rate) * flt(source_parent.conversion_rate)

    return get_mapped_doc(PO, purchase_order, {
        PO: {"doctype": PR, "field_map": {"supplier_warehouse": "supplier_warehouse"}, "validation": {"docstatus": ["=", 1]}},
        POI: {"doctype": PRI,
              "field_map": {"name": "purchase_order_item", "parent": "purchase_order", "bom": "bom", "material_request": "material_request",
                            "material_request_item": "material_request_item", "sales_order": "sales_order", "sales_order_item": "sales_order_item",
                            "wip_composite_asset": "wip_composite_asset"},
              "postprocess": update_item,
              "condition": lambda d: d.name in mine and flt(counted.get(d.name)) > 0 and d.delivered_by_supplier != 1},
        "Purchase Taxes and Charges": {"doctype": "Purchase Taxes and Charges", "reset_value": True},
    }, None, _missing, ignore_permissions=True)


def _missing(source, target):
    # CI run 52569676256: ERPNext's set_missing_values reads the supplier's details with the CALLER's rights unless the receipt itself
    # carries ignore_permissions (buying_controller.set_missing_values -> _get_party_details); branch staff never read suppliers
    from erpnext.buying.doctype.purchase_order.purchase_order import set_missing_values

    target.flags.ignore_permissions = True
    set_missing_values(source, target)


@frappe.whitelist(methods=["POST"])
def count(purchase_order: str, lines, note: str | None = None):
    from paris_erp import audit_log

    user = frappe.session.user
    br = _branches(user)
    if not isinstance(purchase_order, str) or not frappe.db.exists(PO, purchase_order):
        _refuse("BAD_PAYLOAD", _("Unknown purchase order."), frappe.ValidationError)
    frappe.db.sql(f"select name from `tab{PO}` where name = %s for update", (purchase_order,))        # one count at a time per order
    if not _open_order(purchase_order):
        _refuse("NOT_OPEN", _("This order is not waiting for goods."), frappe.ValidationError)
    mine = {x["row"]: x for x in _lines(purchase_order, br) if x["due"] > 0}
    if not mine:
        _refuse("NOT_YOUR_BRANCH", _("This order does not come to your branch."))
    try:
        got = json.loads(lines) if isinstance(lines, str) else list(lines or [])
        counted = {}
        for x in got:
            q = x.get("qty")
            if isinstance(q, bool) or not isinstance(q, (int, float)) or q < 0 or x.get("row") not in mine:
                raise ValueError(str(x)[:80])
            counted[x["row"]] = flt(q)
    except (ValueError, TypeError, AttributeError, json.JSONDecodeError) as e:
        _refuse("BAD_PAYLOAD", _("A count is a list of order lines of your branch with a number of pieces (0 or more): {0}").format(cstr(e)[:80]),
                frappe.ValidationError)
    if not counted or not any(v > 0 for v in counted.values()):
        _refuse("BAD_PAYLOAD", _("Type what you counted."), frappe.ValidationError)
    if _busy(purchase_order, lock=True):
        _refuse("BUSY", _("A count of this order is already waiting for the owner or the accountant."), frappe.ValidationError)
    doc = _draft(purchase_order, counted, mine)
    keep = list(doc.items)
    if br is not None and len({it.warehouse for it in keep}) == 1:
        doc.set_warehouse = keep[0].warehouse
    doc.remarks = cstr(note).strip()[:500] or None
    doc.flags.ignore_permissions = True
    _SANCTIONED.add(id(doc))
    try:
        doc.insert()                     # a draft: the owner or the accountant submits it (prices and accounts are theirs)
    except Exception:
        if br is None:
            raise
        # review 29 Dec (finding 7): an ERPNext message about the draft may name prices or accounts; branch staff get a neutral code, the
        # text goes to the error log for the owner
        frappe.db.rollback()
        frappe.local.message_log = []
        frappe.log_error(title=f"PARIS goods receiving: draft for {purchase_order} not made", message=frappe.get_traceback())
        frappe.db.commit()
        _refuse("RECEIPT_NOT_MADE", _("The receipt could not be recorded; the owner was told. Keep your count on paper."), frappe.ValidationError)
    finally:
        _SANCTIONED.discard(id(doc))
    if br is not None:
        frappe.local.message_log = []    # the supplier price watch's toast (a line differs by more than X%) is the owner's, not the staff's
    diffs = [{"item_code": mine[r]["item_code"], "item_name": mine[r]["item_name"], "due": mine[r]["due"], "counted": counted.get(r, 0.0),
              "difference": round(counted.get(r, 0.0) - mine[r]["due"], 3)} for r in mine if counted.get(r, 0.0) != mine[r]["due"]]
    audit_log.log("goods_counted", PR, doc.name, reason=cstr(note).strip()[:500] or None, branch=", ".join(sorted({it.warehouse for it in keep})),
                  details={"purchase_order": purchase_order, "counted": {mine[r]["item_code"]: q for r, q in counted.items()}, "differences": diffs})
    return {"receipt": doc.name, "differences": diffs}
