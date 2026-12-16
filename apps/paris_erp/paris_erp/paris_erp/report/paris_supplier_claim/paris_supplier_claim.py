"""SUP-PL supplier profit / loss and claim report (F2, top-15 #3, ledger P-09, docs/PARIS_FIFO_SUPPLIER_CLAIM_STUDY.md 6.5).
OWNER ONLY, and only with PUR-VIEW: every figure is a purchase cost. Views: Owner (lot cost, last purchase price, margin, branch, customer), Supplier (what may be sent:
lot cost, invoice number and date, sale price, NO profit, one supplier per run), Price drops (compensation table). Replayed from the stock ledger on every run (lot_ledger.py)."""
import frappe
from frappe import _

from paris_erp import lot_ledger as LL
from paris_erp import supplier_claim
from paris_erp.cost_guard import sees_cost
from paris_erp.owner import is_owner

def C(fieldname, label, fieldtype="Data", width=110, **kw):
    return dict(fieldname=fieldname, label=label, fieldtype=fieldtype, width=width, **kw)

OWNER_COLS = [C("supplier", "Supplier", "Link", 120, options="Supplier"), C("model", "Model"), C("item", "Item", "Link", 120, options="Item"), C("size", "Size", width=60), C("colour", "Colour", width=80),
              C("season", "Season", "Link", 110, options="PARIS Season"), C("invoice", "Purchase Invoice", width=130), C("invoice_date", "Invoice Date", "Date", 100), C("qty", "Qty", "Float", 70),
              C("lot_cost", "Lot Cost", "Currency", 100), C("last_purchase_price", "Last Purchase Price", "Currency", 120), C("effective_price", "Claim Price", "Currency", 100),
              C("sale_price", "Sale Price", "Currency", 100), C("difference", "Difference", "Currency", 100), C("claim", "Claim", "Currency", 100), C("revenue", "Revenue", "Currency", 100),
              C("margin", "Margin", "Currency", 100), C("branch", "Branch (warehouse)", width=130), C("customer", "Customer", width=120)]
SUPPLIER_COLS = [C("model", "Model"), C("item", "Item", width=120), C("size", "Size", width=60), C("colour", "Colour", width=80), C("season", "Season", width=110), C("invoice", "Purchase Invoice", width=130),
                 C("invoice_date", "Invoice Date", "Date", 100), C("qty", "Qty", "Float", 70), C("purchase_price", "Purchase Price", "Currency", 110), C("sale_price", "Sale Price", "Currency", 100),
                 C("difference", "Difference", "Currency", 100), C("claim", "Claim", "Currency", 100)]
DROP_COLS = [C("supplier", "Supplier"), C("model", "Model"), C("item", "Item"), C("size", "Size", width=60), C("colour", "Colour", width=80), C("old_invoice", "Old Invoice"), C("old_date", "Old Date", "Date"),
             C("old_price", "Old Price", "Currency"), C("new_invoice", "New Invoice"), C("new_date", "New Date", "Date"), C("new_price", "New Price", "Currency"),
             C("remaining_qty", "Remaining Old Qty", "Float"), C("difference", "Difference", "Currency"), C("compensation", "Compensation", "Currency"), C("status", "Status"),
             C("sold_later", "Sold Later Qty", "Float"), C("sold_avg", "Sold Avg Price", "Currency"), C("returned", "Returned to Supplier", "Float"), C("in_stock", "In Stock Now", "Float")]


def _join(*parts):
    return " ".join(p for p in parts if p) or None


def _deny():
    frappe.throw(_("The supplier claim report is for the owner only"), frappe.PermissionError)


def execute(filters=None):
    filters = frappe._dict(filters or {})
    # m3 (RF2): sees_cost() is True for every owner, so the real gate is is_owner() (impersonation and owner-identity jobs without proof are excluded there); sees_cost() stays as a second guard if that ever changes
    if not (is_owner() and sees_cost()):
        _deny()
    view = filters.get("view") or "Owner"
    led = supplier_claim.build()
    ps = LL.problem_summary(led.problems)
    unclassified = " ".join(x for x in (
        _("%s stock movements could not be classified and are not in these figures.") % ps["unsupported"] if ps["unsupported"] else None,
        _("%s other ledger problems (negative stock, returns beyond sold, counts beyond stock) may make figures incomplete.") % ps["other"] if ps["other"] else None) if x) or None
    note = _("Provisional: a stock revaluation is still running; run again when it has finished.") if supplier_claim.pending_reposts() else None
    if view == "Price drops":
        rows = [dict(d, sold_later=d["later"]["sold_qty"], sold_avg=d["later"]["sold_avg_price"], returned=d["later"]["returned_to_supplier"], in_stock=d["later"]["in_stock"])
                for d in led.price_drops() if (not filters.get("supplier") or d["supplier"] == filters["supplier"]) and (not filters.get("season") or d["season"] == filters["season"])]
        return DROP_COLS, rows, _join(note, unclassified)
    if view == "Supplier":
        if not filters.get("supplier"):
            frappe.throw(_("Choose one supplier: a supplier version never mixes suppliers"))
        if led.problems:                                                    # n3: warn the owner on screen only; the note is never part of the supplier document
            frappe.msgprint(_("Ledger problems exist (%s): the figures may be incomplete. Check the Owner view before sending this version.") % len(led.problems), indicator="orange")
        rows = led.claim_rows("supplier", season=filters.get("season"), supplier=filters["supplier"])
        return SUPPLIER_COLS, rows, " ".join(x for x in (LL.CONVENTION_LINE, note) if x)
    if view != "Owner":
        frappe.throw(_("Unknown view"))
    return OWNER_COLS, led.claim_rows("owner", season=filters.get("season"), supplier=filters.get("supplier")), _join(note, unclassified)
