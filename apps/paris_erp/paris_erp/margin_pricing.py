"""D-146 (owner, 26 Dec 2026, «حطهم»): PRICING BY PROFIT PERCENTAGE («تسعير بنسبة ربح», /desk/paris-margin-pricing). OWNER ONLY.

receipts() lists the recent submitted purchase receipts; price_plan(receipt, percent, round_to, price_list) shows, for each item of one submitted
receipt (not a return), its cost per piece on it (the line's valuation_rate, per stock unit; the weighted average over its lines), today's price
in the selling price list and the new one (margin_pricing_logic.price_for: the cost plus the percentage, rounded up). apply_price_plan writes the
changed prices to that price list (Item Price, so pricing.log_change keeps the history and the new-price labels find them), with a reason
(reason.check), through the owner's own session, logged (price_by_margin). The selling price list is the receipt warehouse's POS Profile's
(labels._price_list_of_warehouse) unless he names another selling-only list. Everybody but the owner is refused [OWNER_ONLY]: the screen shows
the cost (a System Manager who is not the owner included)."""
import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, today

from paris_erp import labels as LB
from paris_erp import margin_pricing_logic as L

WHAT = "PARIS pricing by profit percentage"


def _refuse(code, msg, exc=frappe.ValidationError):
    frappe.throw(_("[{0}] {1}").format(code, msg), exc, title=_(WHAT))


def _owner_only():
    from paris_erp.owner import is_owner

    if not is_owner(frappe.session.user):
        _refuse("OWNER_ONLY", _("Pricing by profit shows the cost: the owner only."), frappe.PermissionError)


def _receipt(name):
    if not isinstance(name, str) or not frappe.db.exists("Purchase Receipt", name):
        _refuse("NOT_FOUND", _("No such purchase receipt."))
    head = frappe.db.get_value("Purchase Receipt", name, ["docstatus", "is_return", "set_warehouse"], as_dict=True)
    if cint(head.docstatus) != 1 or cint(head.is_return):
        _refuse("NOT_SUBMITTED", _("Only a submitted purchase receipt (not a return) is priced."))
    return head


def _price_list(name, price_list):
    if not price_list:
        whs = frappe.get_all("Purchase Receipt Item", filters={"parent": name}, pluck="warehouse", order_by="idx asc")
        for w in whs:
            price_list = LB._price_list_of_warehouse(w)
            if price_list:
                break
    pl = frappe.db.get_value("Price List", price_list, ["selling", "buying", "enabled"], as_dict=True) if price_list else None
    if not pl or not cint(pl.selling) or cint(pl.buying) or not cint(pl.enabled):
        _refuse("NO_PRICE_LIST", _("No enabled selling price list for this receipt's branch; name one."))
    return price_list


def _rows(name, price_list, percent, round_to):
    try:
        p, r = L.check(percent, round_to)
    except ValueError as e:
        _refuse("BAD_PAYLOAD", str(e))
    lines = frappe.get_all("Purchase Receipt Item", filters={"parent": name}, fields=["item_code", "item_name", "stock_qty", "valuation_rate"],
                           order_by="idx asc")
    codes = sorted({x.item_code for x in lines})
    current = LB._prices(price_list, set(codes))
    rows = L.plan([{"item_code": x.item_code, "qty": x.stock_qty, "cost": x.valuation_rate} for x in lines], current, p, r)
    names = {x.item_code: x.item_name for x in lines}
    for row in rows:
        row["item_name"] = names.get(row["item_code"])
    return p, r, rows


@frappe.whitelist(methods=["GET"])
def receipts():
    _owner_only()
    return frappe.get_all("Purchase Receipt", filters={"docstatus": 1, "is_return": 0}, fields=["name", "supplier_name", "posting_date"],
                          order_by="posting_date desc, creation desc", limit=30)


@frappe.whitelist(methods=["GET"])
def price_plan(receipt: str, percent=None, round_to="5", price_list: str | None = None):
    _owner_only()
    _receipt(receipt)
    pl = _price_list(receipt, price_list)
    p, r, rows = _rows(receipt, pl, percent, round_to)
    return {"receipt": receipt, "price_list": pl, "percent": p, "round_to": r, "rows": rows}


@frappe.whitelist(methods=["POST"])
def apply_price_plan(receipt: str, percent=None, round_to="5", price_list: str | None = None, reason: str | None = None):
    _owner_only()
    from paris_erp import audit_log
    from paris_erp import expenses
    from paris_erp import reason as RQ

    expenses._owner_session("pricing by profit percentage", step_up=True)
    _receipt(receipt)
    pl = _price_list(receipt, price_list)
    RQ.check(reason, 10, _("Pricing by profit percentage"), "Purchase Receipt", receipt)
    p, r, rows = _rows(receipt, pl, percent, round_to)
    changed = []
    uoms = dict(frappe.get_all("Item", filters={"name": ["in", [x["item_code"] for x in rows] or [""]]}, fields=["name", "stock_uom"], as_list=True))
    for row in rows:
        if not row["changes"]:
            continue
        found = frappe.get_all("Item Price", filters={"price_list": pl, "item_code": row["item_code"], "customer": ["is", "not set"],
                                                      "batch_no": ["is", "not set"]}, fields=["name", "uom", "packing_unit", "valid_from", "valid_upto"])
        day = getdate(today())
        # only the row valid today (review 29 Dec, finding 12): a future or an expired price is left as it is
        mine = [f for f in found if (not f.uom or f.uom == uoms.get(row["item_code"])) and flt(f.packing_unit) <= 1
                and (not f.valid_from or getdate(f.valid_from) <= day) and (not f.valid_upto or getdate(f.valid_upto) >= day)]
        if mine:
            for f in mine:
                d = frappe.get_doc("Item Price", f.name)
                d.price_list_rate = row["new_price"]
                d.flags.ignore_permissions = True
                d.save()
        else:
            d = frappe.get_doc({"doctype": "Item Price", "price_list": pl, "item_code": row["item_code"], "price_list_rate": row["new_price"],
                                "uom": uoms.get(row["item_code"])})
            d.flags.ignore_permissions = True
            d.insert()
        changed.append({"item_code": row["item_code"], "before": row["current_price"], "after": row["new_price"]})
    audit_log.log("price_by_margin", "Purchase Receipt", receipt, reason=reason,
                  details={"price_list": pl, "percent": p, "round_to": r, "changed": changed})
    return {"receipt": receipt, "price_list": pl, "changed": len(changed), "rows": rows}
