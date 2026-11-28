"""Money that enters or leaves a POS drawer outside the sales invoices of the shift (docs/PARIS_POS_API.md, V9):
PARIS Cash Moves and gift cards sold or topped up during the shift. ERPNext's closing only knows the invoices, so the
PARIS closing check (cash_difference._server_numbers) adds these amounts to the expected amount of each mode."""
import frappe
from frappe.utils import flt


def drawer_extras(pos_opening_entry):
    """{mode_of_payment: amount} for the shift: cash moves (In +, Out -) and gift card issues / top-ups."""
    out = {}
    if not pos_opening_entry:
        return out
    if frappe.db.table_exists("PARIS Cash Move"):
        for m in frappe.get_all("PARIS Cash Move", filters={"pos_opening_entry": pos_opening_entry, "docstatus": 1},
                                fields=["mode_of_payment", "direction", "amount"]):
            out[m.mode_of_payment] = flt(out.get(m.mode_of_payment)) + (flt(m.amount) if m.direction == "In" else -flt(m.amount))
    if frappe.db.table_exists("PARIS Gift Card Entry"):
        for e in frappe.get_all("PARIS Gift Card Entry", filters={"pos_opening_entry": pos_opening_entry,
                                                                  "entry_type": ["in", ["Issue", "Top Up"]]},
                                fields=["mode_of_payment", "amount"]):
            if e.mode_of_payment:
                out[e.mode_of_payment] = flt(out.get(e.mode_of_payment)) + flt(e.amount)
    return out
