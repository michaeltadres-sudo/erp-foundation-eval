"""Price history for offline sales (review finding 2). sync_offline prices an offline sale at the server price that
was valid when it was made; a price changed afterwards must not change what the customer was charged. Every change of
an Item Price's rate is logged in PARIS Price Change (Item Price on_update), and price_at() reads it back."""
import frappe
from frappe.utils import flt, get_datetime


def log_change(doc, method=None):
    before = doc.get_doc_before_save()
    if not before or abs(flt(before.price_list_rate) - flt(doc.price_list_rate)) < 1e-9:
        return
    frappe.get_doc({"doctype": "PARIS Price Change", "item_price": doc.name, "item_code": doc.item_code, "price_list": doc.price_list,
                    "old_rate": flt(before.price_list_rate), "new_rate": flt(doc.price_list_rate)}).insert(ignore_permissions=True)


def price_at(price_list, codes, when):
    """{item_code: rate} valid at `when` for a price list (rows for a single customer are ignored). An item whose
    Item Price did not exist yet at that time is left out (unknown)."""
    out = {}
    d = get_datetime(when)
    rows = frappe.get_all("Item Price", filters={"price_list": price_list, "item_code": ["in", list(codes)]},
                          fields=["name", "item_code", "price_list_rate", "customer", "valid_from", "valid_upto", "creation"])
    for p in rows:
        if p.customer or get_datetime(p.creation) > d:
            continue
        if (p.valid_from and get_datetime(p.valid_from).date() > d.date()) or (p.valid_upto and get_datetime(p.valid_upto).date() < d.date()):
            continue
        later = frappe.get_all("PARIS Price Change", filters={"item_price": p.name, "creation": [">", when]}, fields=["old_rate"],
                               order_by="creation asc", limit=1)
        out[p.item_code] = flt(later[0].old_rate) if later else flt(p.price_list_rate)
    return out
