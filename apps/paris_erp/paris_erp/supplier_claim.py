"""F2 SUP-PL: the Frappe side of the supplier claim report: reads the stock ledger and voucher rows, builds the events and replays them in lot_ledger.py (pure, tested).
Not run against a bench yet (status doc). Read-only: nothing here writes. Cost data: callers must be the owner with PUR-VIEW (paris_supplier_claim report)."""
import frappe

from paris_erp import lot_ledger as LL

PURCHASE = ("Purchase Receipt", "Purchase Invoice")
SALES = ("Sales Invoice", "POS Invoice", "Delivery Note")


def _meta_has(doctype, field):
    return bool(frappe.get_meta(doctype).has_field(field))


def pending_reposts():
    """6.6: the report is provisional while a Repost Item Valuation is queued or running."""
    return frappe.db.count("Repost Item Valuation", {"status": ["in", ["Queued", "In Progress"]], "docstatus": 1})


def _details(child, parent_fields, child_fields, names):
    if not names:
        return {}
    pf = [f for f in parent_fields if _meta_has(child.replace(" Item", "").replace(" Detail", ""), f)]
    cf = [f for f in child_fields if _meta_has(child, f)]
    rows = frappe.get_all(child, filters={"name": ["in", list(names)]}, fields=["name", "parent"] + cf)
    parents = {r["parent"] for r in rows}
    ptype = child.replace(" Item", "").replace(" Detail", "")
    pdocs = {p["name"]: p for p in frappe.get_all(ptype, filters={"name": ["in", list(parents)]}, fields=["name"] + pf)} if parents else {}
    return {r["name"]: dict(pdocs.get(r["parent"], {}), **r) for r in rows}


def load_rows(item_codes=None):
    """Stock ledger entries (not cancelled) in posting order, joined with the voucher line they came from. item_codes (F19): only these items
    (the lot replay is per item, so a subset replays the same lots); None = every item, as before."""
    filters = {"is_cancelled": 0}
    if item_codes is not None:
        filters["item_code"] = ["in", list(item_codes) or [""]]
    sle = frappe.get_all("Stock Ledger Entry", filters=filters, limit_page_length=0, order_by="posting_date asc, posting_time asc, creation asc",
                         fields=["name", "voucher_type", "voucher_no", "voucher_detail_no", "item_code", "warehouse", "actual_qty", "qty_after_transaction", "valuation_rate", "posting_date"])
    by = {}
    for r in sle:
        by.setdefault(r["voucher_type"], set()).add(r["voucher_detail_no"])
    det = {
        "Purchase Receipt": _details("Purchase Receipt Item", ["supplier", "posting_date", "is_return", "return_against", "is_internal_supplier", "inter_company_reference"],
                                     ["base_net_rate", "conversion_factor", "paris_season"], by.get("Purchase Receipt")),
        "Purchase Invoice": _details("Purchase Invoice Item", ["supplier", "posting_date", "is_return", "return_against", "is_internal_supplier", "inter_company_invoice_reference"],
                                     ["base_net_rate", "conversion_factor", "paris_season"], by.get("Purchase Invoice")),
        "Sales Invoice": _details("Sales Invoice Item", ["customer", "is_return", "return_against", "is_internal_customer"], ["base_net_rate", "conversion_factor", "sales_invoice_item"], by.get("Sales Invoice")),
        "POS Invoice": _details("POS Invoice Item", ["customer", "is_return", "return_against"], ["base_net_rate", "conversion_factor", "pos_invoice_item"], by.get("POS Invoice")),
        "Delivery Note": _details("Delivery Note Item", ["customer", "is_return", "return_against", "is_internal_customer"], ["base_net_rate", "conversion_factor", "dn_detail"], by.get("Delivery Note")),
        "Stock Entry": _details("Stock Entry Detail", ["stock_entry_type", "purpose", "is_opening"], ["s_warehouse", "t_warehouse", "basic_rate"], by.get("Stock Entry")),
        "Stock Reconciliation": _details("Stock Reconciliation Item", ["purpose"], [], by.get("Stock Reconciliation")),
    }
    items = {i["name"]: i for i in frappe.get_all("Item", filters={"name": ["in", list({r["item_code"] for r in sle})]}, fields=["name", "variant_of"])} if sle else {}
    out = []
    for n, r in enumerate(sle, 1):
        d = det.get(r["voucher_type"], {}).get(r["voucher_detail_no"], {})
        m = items.get(r["item_code"], {})
        out.append(dict(
            seq=n, qty_after=r.get("qty_after_transaction") if r["voucher_type"] == "Stock Reconciliation" else None, voucher_type=r["voucher_type"], voucher_no=r["voucher_no"], detail=r["voucher_detail_no"], item=r["item_code"], wh=r["warehouse"], qty=r["actual_qty"],
            posting_date=d.get("posting_date") or r["posting_date"], net_rate=d.get("base_net_rate") if d.get("base_net_rate") is not None else (d.get("basic_rate") if r["voucher_type"] == "Stock Entry" else r.get("valuation_rate") if r["voucher_type"] == "Stock Reconciliation" else None),
            conversion_factor=d.get("conversion_factor") or 1, purpose=d.get("purpose"), season=d.get("paris_season"), supplier=d.get("supplier"), customer=d.get("customer"),
            is_return=d.get("is_return"), return_against=d.get("return_against"), internal_supplier=d.get("is_internal_supplier"),
            inter_company_ref=d.get("inter_company_invoice_reference") or d.get("inter_company_reference"), internal_customer=d.get("is_internal_customer"),
            against_detail=d.get("sales_invoice_item") or d.get("pos_invoice_item") or d.get("dn_detail"), se_type=d.get("stock_entry_type"), is_opening=d.get("is_opening"),
            s_warehouse=d.get("s_warehouse"), t_warehouse=d.get("t_warehouse"), model=m.get("variant_of") or r["item_code"]))
    return out


def build():
    return LL.Ledger().apply(LL.events_from_ledger(load_rows()))
